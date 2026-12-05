"""Contract test for python/replace.py (TS-22 Testing point 1, R-22).

Runs the real file in a subprocess against a fake `opami_protect`. Stdlib only.
"""

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import replace_fakes as fx  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "python" / "replace.py"
FIXTURE = ROOT / "scripts" / "ci" / "tests" / "fixtures" / "replace_example" / "python"
KEY_MESSAGE = "Set OPAMI_API_KEY first"


class Run:
    returncode = 0
    stdout = ""
    stderr = ""
    calls: list = []
    stand_in: list = []
    has_record = False
    has_stand_in = False


def run_example(variant="main", key="dummy", throw=False) -> Run:
    subs = fx.VARIANTS[variant]
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "fake_record.jsonl"
        env = {k: v for k, v in os.environ.items()
               if k not in ("OPAMI_API_KEY", "PYTHONPATH", "FAKE_DETECT_THROW")}
        env["PYTHONPATH"] = str(FIXTURE)
        env["OPAMI_CI_RECORD_DIR"] = tmp
        env["FAKE_RECORD"] = str(record)
        env["FAKE_DETECT_RESULT"] = json.dumps({
            "replaced_text": fx.replaced_text(subs),
            "replacements": fx.replacements(subs),
            "detections": [],
        })
        if key is not None:
            env["OPAMI_API_KEY"] = key
        if throw:
            env["FAKE_DETECT_THROW"] = "1"
        proc = subprocess.run(
            [sys.executable, "python/replace.py"], cwd=ROOT, env=env,
            capture_output=True, text=True, encoding="utf-8",
        )
        run = Run()
        run.returncode, run.stdout, run.stderr = proc.returncode, proc.stdout, proc.stderr
        run.has_record = record.exists()
        run.calls = [json.loads(ln) for ln in record.read_text(encoding="utf-8").splitlines()] \
            if run.has_record else []
        stand_in = Path(tmp) / "stand_in.jsonl"
        run.has_stand_in = stand_in.exists()
        run.stand_in = [json.loads(ln) for ln in stand_in.read_text(encoding="utf-8").splitlines()] \
            if run.has_stand_in else []
        return run


class RunTest(unittest.TestCase):
    def test_1_request(self) -> None:
        run = run_example()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(
            [(c["call"], c["args"], c["kwargs"]) for c in run.calls],
            [("OpamiProtect", [], {}), ("detect", [fx.TICKET], {"output": "replace"})],
        )

    def check_prefix(self, variant: str) -> Run:
        run = run_example(variant)
        self.assertEqual(run.returncode, 0, run.stderr)
        expected = ("Sent to the model: " + fx.replaced_text(fx.VARIANTS[variant]) + "\n"
                    + "Answer: " + fx.EXPECTED_ANSWER[variant] + "\n")
        self.assertTrue(run.stdout.startswith(expected), run.stdout)
        return run

    def test_3_printed_output(self) -> None:
        run = self.check_prefix("main")
        block = run.stdout[run.stdout.index("Answer: "):]
        for _, _, _, fake in fx.SUBS:
            self.assertNotIn(fake, block)

    def test_4_ambiguous_cascade_empty(self) -> None:
        run = self.check_prefix("ambiguous")
        self.assertEqual(run.stdout.count("[REDACTED]"), 4)  # twice sent, twice answered
        self.assertEqual(fx.EXPECTED_ANSWER["ambiguous"].count("[REDACTED]"), 2)
        run = self.check_prefix("cascade")
        self.assertIn("Ana Silva", run.stdout.split("Answer: ", 1)[1])
        self.assertNotIn("Ana Bruno Costa", run.stdout)
        self.check_prefix("empty")

    def test_5_missing_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example(key=key)
                self.assertEqual(run.returncode, 1)
                self.assertEqual(run.stderr.strip(), KEY_MESSAGE)
                self.assertFalse(run.has_record)
                self.assertFalse(run.has_stand_in)

    def test_6_sdk_error(self) -> None:
        run = run_example(throw=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "")
        self.assertFalse(run.has_stand_in)


def is_name(node, name) -> bool:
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

    def attr_calls(self, name):
        return [n for n in ast.walk(self.tree) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and n.func.attr == name]

    def test_size_and_header(self) -> None:
        self.assertLess(len(self.lines), 60)
        head = "\n".join(self.lines[:5])
        for word in ("live", "2x", "pseudonymisation, not anonymity"):
            self.assertIn(word, head)
        self.assertNotIn("beta", head.lower())

    def test_readme_entry_says_live_not_beta(self) -> None:
        entry = next(ln for ln in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
                     if ln.startswith("- `python/replace.py`"))
        self.assertIn("2x", entry)
        self.assertNotIn("beta", entry.lower())

    def test_ticket_is_the_shared_sample(self) -> None:
        values = [ast.literal_eval(n.value) for n in self.tree.body
                  if isinstance(n, ast.Assign) and any(is_name(t, "ticket") for t in n.targets)]
        self.assertEqual(values, [fx.TICKET])

    def test_imports_and_guard(self) -> None:
        body = self.tree.body
        at = next(i for i, n in enumerate(body) if isinstance(n, ast.If))
        before = [n for n in body[:at] if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual([a.name for n in before if isinstance(n, ast.Import) for a in n.names],
                         ["os", "re", "sys"])
        self.assertEqual(len(before), 3)
        after = [n for n in body[at + 1:] if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual(len(after), 1)
        self.assertIsInstance(after[0], ast.ImportFrom)
        node = after[0]
        assert isinstance(node, ast.ImportFrom)
        self.assertEqual(node.module, "opami_protect")

    def test_one_detect_call(self) -> None:
        calls = self.attr_calls("detect")
        self.assertEqual(len(calls), 1)
        call = calls[0]
        self.assertEqual(len(call.args), 1)
        self.assertTrue(is_name(call.args[0], "ticket"))
        self.assertEqual(len(call.keywords), 1)
        self.assertEqual(call.keywords[0].arg, "output")
        self.assertEqual(ast.literal_eval(call.keywords[0].value), "replace")
        self.assertEqual(self.attr_calls("protect"), [])
        self.assertEqual(self.attr_calls("restore"), [])
        for word in ("seed", "locale", "exclude", "api_key", "base_url", "OPAMI_BASE_URL"):
            self.assertNotIn(word, self.source)

    def test_step_3_shape(self) -> None:
        name = next(t.id for n in self.tree.body
                    if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                    and isinstance(n.value.func, ast.Attribute) and n.value.func.attr == "detect"
                    for t in n.targets[:1] if isinstance(t, ast.Name))
        expected = f"call_model('Draft a short reply to this ticket:\\n' + {name}.replaced_text)"
        steps = [ast.unparse(n.value) for n in self.tree.body
                 if isinstance(n, ast.Assign) and any(is_name(t, "answer") for t in n.targets)]
        self.assertEqual(steps[0], expected)

    def test_step_4_reads_replacements(self) -> None:
        attrs = {n.attr for n in ast.walk(self.tree) if isinstance(n, ast.Attribute)}
        for attr in ("replacements", "value", "start", "end"):
            self.assertIn(attr, attrs)
        self.assertNotIn("detections", attrs)

    def test_markers_in_order(self) -> None:
        markers = ["# 1. Send text", "# 2. Get badges back", "# 3. Call your model",
                   "# 4. Put real details back"]
        positions = []
        for marker in markers:
            hits = [i for i, ln in enumerate(self.lines) if ln.startswith(marker)]
            self.assertEqual(len(hits), 1, marker)
            positions.append(hits[0])
        self.assertEqual(positions, sorted(positions))

    def test_stand_in_shape(self) -> None:
        self.assertIn("def call_model(prompt):", self.lines)


class SharedDataCheckerTest(unittest.TestCase):
    @unittest.skipUnless((ROOT / "scripts" / "ci" / "check_replace_run.py").exists(),
                         "check_replace_run.py not present yet")
    def test_8_one_source_of_data(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts" / "ci"))
        import check_replace_run  # type: ignore  # noqa: E402
        self.assertEqual(check_replace_run.TICKET, fx.TICKET)


if __name__ == "__main__":
    unittest.main()
