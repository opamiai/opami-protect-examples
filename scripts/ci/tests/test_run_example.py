"""Tests for scripts/ci/run_example.sh with fake commands (TS-28). Stdlib only."""

import os
import shlex
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "run_example.sh"
HAS_JQ = shutil.which("jq") is not None


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


def fake(text: str, code: int = 0) -> list[str]:
    return ["bash", "-c", f"printf '%b' {shlex.quote(text)}; exit {code}"]


class AnswerMode(unittest.TestCase):
    def fails(self, text: str, reason: str, code: int = 0) -> None:
        r = run("answer", *fake(text, code))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(reason, r.stderr)

    def test_pass(self) -> None:
        r = run("answer", *fake(r"Sent to the model: [PERSON_1]\nAnswer: Thanks:\nhi Ana Silva\n"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Sent to the model: [PERSON_1]", r.stdout)
        self.assertIn("run_example: OK", r.stdout)

    def test_exit_code(self) -> None:
        self.fails(r"Answer: Ana Silva\n", "exit 3", 3)

    def test_no_answer(self) -> None:
        self.fails(r"hello Ana Silva\n", "no Answer: line")

    def test_two_answers(self) -> None:
        self.fails(r"Answer: Ana Silva\nAnswer: Ana Silva\n", "2 Answer: lines")

    def test_lacks_name(self) -> None:
        self.fails(r"Answer: Thanks\nhi\n", "Answer: block lacks Ana Silva")

    def test_name_only_before(self) -> None:
        self.fails(r"Ana Silva\nAnswer: Thanks:\nhi\n", "Answer: block lacks Ana Silva")

    def test_placeholder_on_answer_line(self) -> None:
        self.fails(r"Answer: Ana Silva [PERSON_1]\n", "placeholder left: [PERSON_1]")

    def test_placeholder_after(self) -> None:
        self.fails(r"Answer: Thanks Ana Silva:\nhi [PERSON_1]\n", "placeholder left: [PERSON_1]")


class JsonLinesMode(unittest.TestCase):
    def setUp(self) -> None:
        if not HAS_JQ:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("jq is required")
            self.skipTest("jq not installed")

    def test_pass(self) -> None:
        r = run("json-lines", "2", *fake(r'{"detections":[]}\n{"detections":[]}\n'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("run_example: OK", r.stdout)

    def test_blank_lines_ignored(self) -> None:
        r = run("json-lines", "2", *fake(r'{"detections":[]}\n\n\n{"detections":[]}\n'))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_one_line(self) -> None:
        r = run("json-lines", "2", *fake(r'{"detections":[]}\n'))
        self.assertEqual(r.returncode, 1)
        self.assertIn("expected 2 lines, got 1", r.stderr)

    def test_not_json(self) -> None:
        r = run("json-lines", "2", *fake(r'{"detections":[]}\nnot json\n'))
        self.assertEqual(r.returncode, 1)
        self.assertIn("line 2 is not a detect response", r.stderr)

    def test_wrong_shape(self) -> None:
        r = run("json-lines", "2", *fake(r'{"detections":[]}\n{"x":1}\n'))
        self.assertEqual(r.returncode, 1)
        self.assertIn("line 2 is not a detect response", r.stderr)


class Usage(unittest.TestCase):
    def test_usage(self) -> None:
        cases: tuple[list[str], ...] = (
            [],
            ["bogus", "true"],
            ["answer"],
            ["json-lines", "2"],
            ["json-lines", "0", "true"],
            ["json-lines", "x", "true"],
        )
        for args in cases:
            with self.subTest(args=args):
                r = run(*args)
                self.assertEqual(r.returncode, 2)
                self.assertIn("usage: run_example.sh", r.stderr)


if __name__ == "__main__":
    unittest.main()
