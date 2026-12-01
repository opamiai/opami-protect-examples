"""Contract test for js/replace.mjs (TS-22 Testing point 2, R-22).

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

import replace_fakes as fx  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "js" / "replace.mjs"
REGISTER = Path(__file__).resolve().parent / "fixtures" / "replace_example" / "js" / "register.mjs"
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


def utf16(text: str, cp: int) -> int:
    """UTF-16 index of code-point index `cp` in `text`."""
    return len(text[:cp].encode("utf-16-le")) // 2


class Run:
    def __init__(self, code: int, stdout: str, stderr: str, records: list[dict[str, Any]]):
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
        self.records = records

    def calls(self, name: str) -> list[dict[str, Any]]:
        return [r for r in self.records if r["call"] == name]


def run_example(
    variant: str = "main",
    key: str | None = "dummy",
    throw: bool = False,
    ticket: str = fx.TICKET,
    example: Path = EXAMPLE,
    root: Path = ROOT,
    code_points: bool = False,
) -> Run:
    subs = fx.VARIANTS[variant]
    reps = fx.replacements(subs, ticket)
    if not code_points:
        reps = [
            {**r, "start": utf16(ticket, r["start"]), "end": utf16(ticket, r["end"])} for r in reps
        ]
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("NODE_OPTIONS", "OPAMI_API_KEY", "FAKE_DETECT_THROW")
    }
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "record.jsonl"
        env["OPAMI_CI_RECORD_DIR"] = tmp
        env["OPAMI_CI_REPO_ROOT"] = str(root)
        env["FAKE_RECORD"] = str(record)
        env["FAKE_DETECT_RESULT"] = json.dumps(
            {
                "replaced_text": fx.replaced_text(subs, ticket),
                "replacements": reps,
                "detections": [],
            }
        )
        if throw:
            env["FAKE_DETECT_THROW"] = "1"
        if key is not None:
            env["OPAMI_API_KEY"] = key
        proc = subprocess.run(
            ["node", "--import", str(REGISTER), str(example.relative_to(root))],
            cwd=root,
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


def expected_prefix(variant: str, ticket: str = fx.TICKET) -> str:
    return (
        "Sent to the model: " + fx.replaced_text(fx.VARIANTS[variant], ticket) + "\n"
        + "Answer: " + fx.EXPECTED_ANSWER[variant] + "\n"
    )


class RunTest(NodeCase):
    def test_1_request(self) -> None:
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.records[0], {"call": "OpamiProtect", "args": []})
        detects = run.calls("detect")
        self.assertEqual(len(detects), 1)
        self.assertEqual(detects[0]["args"], [{"text": fx.TICKET, "output": "replace"}])
        self.assertEqual(len(run.records), 2)

    def test_2_what_the_model_got(self) -> None:
        # The stand-in echoes its prompt after the instruction line, so the printed
        # answer proves the prompt was INSTRUCTION + replacedText with no original.
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        sent = fx.replaced_text(fx.SUBS)
        for original, _, _, _ in fx.SUBS:
            if original != "Ana":
                self.assertNotIn(original, sent)
        self.assertIn("Sent to the model: " + sent + "\n", run.stdout)

    def test_3_printed_output(self) -> None:
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        self.assertTrue(run.stdout.startswith(expected_prefix("main")), run.stdout)
        block = run.stdout[run.stdout.index("Answer: "):]
        for _, _, _, fake in fx.SUBS:
            self.assertNotIn(fake, block)

    def test_4_ambiguous_cascade_empty(self) -> None:
        for variant in ("ambiguous", "cascade", "empty"):
            with self.subTest(variant=variant):
                run = run_example(variant)
                self.assertEqual(run.code, 0, run.stderr)
                self.assertTrue(run.stdout.startswith(expected_prefix(variant)), run.stdout)
        run = run_example("ambiguous")
        self.assertEqual(run.stdout.count("[REDACTED]"), 4)
        run = run_example("cascade")
        self.assertNotIn("Ana Bruno Costa", run.stdout)

    def test_5_missing_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example(key=key)
                self.assertEqual(run.code, 1)
                self.assertEqual(run.stderr.removesuffix("\n"), KEY_MESSAGE)
                self.assertEqual(run.stdout, "")
                self.assertEqual(run.records, [])

    def test_6_sdk_error(self) -> None:
        run = run_example(throw=True)
        self.assertNotEqual(run.code, 0)
        self.assertEqual(run.stdout, "")


class NonBmpTest(NodeCase):
    def mini_repo(self, tmp: str) -> tuple[Path, Path]:
        root = Path(tmp)
        (root / "js").mkdir()
        source = EXAMPLE.read_text(encoding="utf-8")
        # Swap only the first ticket line: the emoji is the non-BMP difference.
        copy = source.replace(fx.TICKET[: len("👋 Ana Silva")], fx.TICKET_NON_BMP[: len("🙂 Ana Silva")], 1)
        self.assertNotEqual(copy, source)
        example = root / "js" / "replace.mjs"
        example.write_text(copy, encoding="utf-8")
        return root, example

    def test_utf16_offsets_restore_every_original(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, example = self.mini_repo(tmp)
            run = run_example(ticket=fx.TICKET_NON_BMP, example=example, root=root)
            self.assertEqual(run.code, 0, run.stderr)
            answer = run.stdout[run.stdout.index("Answer: "):].removeprefix("Answer: ")
            self.assertEqual(answer, fx.EXPECTED_ANSWER["main"].replace("👋", "🙂") + "\n")
            for original, _, _, _ in fx.SUBS:
                self.assertIn(original, answer)

    def test_code_point_offsets_fail_the_negative_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, example = self.mini_repo(tmp)
            run = run_example(
                ticket=fx.TICKET_NON_BMP, example=example, root=root, code_points=True
            )
            self.assertEqual(run.code, 0, run.stderr)
            wanted = "Answer: " + fx.EXPECTED_ANSWER["main"].replace("👋", "🙂") + "\n"
            self.assertNotIn(wanted, run.stdout)


class SourceContractTest(unittest.TestCase):
    source: str
    lines: list[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.source = EXAMPLE.read_text(encoding="utf-8")
        cls.lines = cls.source.splitlines()

    def test_size_and_header(self) -> None:
        self.assertLess(len(self.lines), 60)
        head = "\n".join(self.lines[:5])
        for word in ("live", "2x", "pseudonymisation, not anonymity"):
            self.assertIn(word, head)
        self.assertNotIn("beta", head.lower())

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

    def test_one_detect_call(self) -> None:
        pattern = r'\.detect\(\{\s*text:\s*ticket,\s*output:\s*"replace"\s*\}\)'
        self.assertEqual(len(re.findall(pattern, self.source)), 1)
        self.assertEqual(len(re.findall(r"\.detect\(", self.source)), 1)

    def test_banned_words(self) -> None:
        for word in (
            ".protect(", ".restore(", "seed", "locale", "exclude", "apiKey", "baseURL",
            "OPAMI_BASE_URL", ".detections", "RegExp.escape",
        ):
            self.assertNotIn(word, self.source)

    def test_step_3_shape(self) -> None:
        pattern = r'callModel\("Draft a short reply to this ticket:\\n" \+ result\.replacedText\)'
        self.assertEqual(len(re.findall(pattern, self.source)), 1)

    def test_step_4_reads_replacements(self) -> None:
        self.assertIn(".replacements", self.source)
        self.assertIn(".value", self.source)

    def test_stand_in_shape(self) -> None:
        match = re.search(
            r'^function callModel\(prompt\) \{\n(?:  //.*\n)*'
            r'  return ("(?:[^"\\\n]|\\.)*") \+ prompt\.slice\(prompt\.indexOf\("\\n"\) \+ 1\);\n\}$',
            self.source,
            re.M,
        )
        assert match is not None
        self.assertEqual(json.loads(match.group(1)), fx.STAND_IN_SENTENCE)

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


if __name__ == "__main__":
    unittest.main()
