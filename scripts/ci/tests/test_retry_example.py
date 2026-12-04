"""Contract test for python/retry.py (TS-23 Testing point 1, R-23).

Runs the real file in a subprocess against a fake `opami_protect`. Stdlib only.
"""

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import retry_fakes as fx  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "python" / "retry.py"
FIXTURE = ROOT / "scripts" / "ci" / "tests" / "fixtures" / "retry_example" / "python"
KEY_MESSAGE = "Set OPAMI_API_KEY first"


class Run:
    returncode = 0
    stdout = ""
    stderr = ""
    calls: list = []
    has_record = False

    @property
    def protects(self):
        return [c for c in self.calls if c["call"] == "protect"]

    @property
    def keys(self):
        return [c["kwargs"]["idempotency_key"] for c in self.protects]


def run_example(script, key="dummy") -> Run:
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "fake_record.jsonl"
        env = {k: v for k, v in os.environ.items()
               if k not in ("OPAMI_API_KEY", "PYTHONPATH", "FAKE_RECORD", "FAKE_SCRIPT")}
        env["PYTHONPATH"] = str(FIXTURE)
        env["FAKE_RECORD"] = str(record)
        env["FAKE_SCRIPT"] = json.dumps(script)
        if key is not None:
            env["OPAMI_API_KEY"] = key
        proc = subprocess.run(
            [sys.executable, "python/retry.py"], cwd=ROOT, env=env,
            capture_output=True, text=True, encoding="utf-8",
        )
        run = Run()
        run.returncode, run.stdout, run.stderr = proc.returncode, proc.stdout, proc.stderr
        run.has_record = record.exists()
        run.calls = []
        if run.has_record:
            run.calls = [json.loads(line) for line in
                         record.read_text(encoding="utf-8").splitlines()]
        return run


class RetryExampleTest(unittest.TestCase):
    def assert_same_key(self, run, count):
        self.assertEqual(len(run.protects), count)
        for c in run.protects:
            self.assertEqual(c["args"], [fx.TICKET])
            self.assertEqual(set(c["kwargs"]), {"idempotency_key"})
        keys = run.keys
        self.assertEqual(len(set(keys)), 1)
        self.assertRegex(keys[0], fx.KEY_RE)

    def test_1_ok(self):
        run = run_example(["ok"])
        self.assertEqual(run.calls[0], {"call": "OpamiProtect", "args": [], "kwargs": {}})
        self.assert_same_key(run, 1)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stdout, fx.EXPECTED_STEPS)
        self.assertEqual(run.stderr, "")

    def test_2_drop_then_ok(self):
        run = run_example(["drop", "ok"])
        self.assert_same_key(run, 2)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n" + fx.EXPECTED_STEPS)
        self.assertEqual(run.stderr, "")

    def test_3_timeout_then_ok(self):
        run = run_example(["timeout", "ok"])
        self.assert_same_key(run, 2)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n" + fx.EXPECTED_STEPS)
        self.assertEqual(run.stderr, "")

    def test_4_drop_then_reused(self):
        run = run_example(["drop", "reused"])
        self.assert_same_key(run, 2)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n")
        self.assertEqual(run.stderr, fx.REUSED_MESSAGE + "\n")
        self.assertNotIn("Traceback", run.stderr)

    def test_5_drop_then_drop(self):
        run = run_example(["drop", "drop"])
        self.assert_same_key(run, 2)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n")

    def test_6_drop_then_credit(self):
        run = run_example(["drop", "credit"])
        self.assert_same_key(run, 2)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("InsufficientCreditError", run.stderr)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n")

    def test_7_first_call_errors_are_not_retried(self):
        for script in (["credit"], ["reused"]):
            with self.subTest(script=script):
                run = run_example(script)
                self.assertEqual(len(run.protects), 1)
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(run.stdout, "")

    def test_8_fresh_key_per_run(self):
        a = run_example(["ok"]).keys
        b = run_example(["ok"]).keys
        self.assertEqual(len(a), 1)
        self.assertEqual(len(b), 1)
        self.assertNotEqual(a[0], b[0])

    def test_9_missing_key(self):
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example(["ok"], key=key)
                self.assertEqual(run.returncode, 1)
                err = run.stderr.replace("\r\n", "\n")
                if err.endswith("\n"):
                    err = err[:-1]
                self.assertEqual(err, KEY_MESSAGE)
                self.assertEqual(run.stdout, "")
                self.assertFalse(run.has_record)


class SourceContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = EXAMPLE.read_text(encoding="utf-8")
        cls.lines = cls.src.splitlines()
        cls.tree = ast.parse(cls.src)

    def line_of(self, text):
        return next(i for i, ln in enumerate(self.lines) if ln.strip() == text)

    def protect_calls(self):
        return [n for n in ast.walk(self.tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "protect"]

    def names_in(self, node):
        return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}

    def test_size_and_pseudonymisation(self):
        self.assertLess(len(self.lines), 60)
        self.assertTrue(any("pseudonymisation" in ln for ln in self.lines[:5]))

    def test_ticket(self):
        values = [ast.literal_eval(n.value) for n in self.tree.body
                  if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == "ticket" for t in n.targets)]
        self.assertEqual(values, [fx.TICKET])

    def test_imports_and_guard(self):
        body = self.tree.body
        self.assertEqual([getattr(n, "names")[0].name for n in body[:3]], ["os", "sys", "uuid"])
        self.assertTrue(all(isinstance(n, ast.Import) for n in body[:3]))
        self.assertIsInstance(body[3], ast.If)
        self.assertIsInstance(body[4], ast.ImportFrom)
        self.assertEqual(body[4].module, "opami_protect")
        self.assertIn("IdempotencyKeyReusedError", [a.name for a in body[4].names])
        self.assertEqual(
            [n for n in body if isinstance(n, (ast.Import, ast.ImportFrom))], body[:3] + [body[4]])

    def test_text_bans(self):
        for banned in ("api_key", "base_url", "OPAMI_BASE_URL", "output=", "replace", "exclude"):
            self.assertNotIn(banned, self.src)

    def test_no_loops(self):
        banned = (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp,
                  ast.DictComp, ast.GeneratorExp)
        self.assertEqual([n for n in ast.walk(self.tree) if isinstance(n, banned)], [])

    def test_protect_calls(self):
        calls = self.protect_calls()
        self.assertEqual(len(calls), 2)
        for c in calls:
            self.assertEqual(len(c.args), 1)
            self.assertIsInstance(c.args[0], ast.Name)
            self.assertEqual(c.args[0].id, "ticket")
            self.assertEqual(len(c.keywords), 1)
            kw = c.keywords[0]
            self.assertEqual(kw.arg, "idempotency_key")
            self.assertIsInstance(kw.value, ast.Name)
            self.assertEqual(kw.value.id, "key")

    def test_key_assigned_once_in_setup(self):
        marker = self.line_of("# 1. Send text") + 1  # 1-based line of the marker
        assigns = [n for n in ast.walk(self.tree) if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "key" for t in n.targets)]
        self.assertEqual(len(assigns), 1)
        a = assigns[0]
        self.assertIn(a, self.tree.body)
        self.assertLess(a.lineno, marker)
        self.assertIsInstance(a.value, ast.BinOp)
        first = a.value.left
        self.assertIsInstance(first, ast.Constant)
        self.assertEqual(first.value, "ticket-2041-")

    def test_retry_structure(self):
        outer = next(n for n in self.tree.body if isinstance(n, ast.Try))
        outer_names = [self.names_in(h.type) for h in outer.handlers]
        self.assertEqual(len(outer.handlers), 1)
        self.assertIn("APIConnectionError", outer_names[0])
        self.assertIn("APITimeoutError", outer_names[0])
        handler = outer.handlers[0]
        inner = next(n for n in handler.body if isinstance(n, ast.Try))
        calls = self.protect_calls()
        in_handler = [c for c in calls if any(c is x for s in handler.body for x in ast.walk(s))]
        self.assertEqual(len(in_handler), 1)
        self.assertEqual(len(inner.handlers), 1)
        self.assertIn("IdempotencyKeyReusedError", self.names_in(inner.handlers[0].type))
        exits = [n for s in inner.handlers[0].body for n in ast.walk(s)
                 if isinstance(n, ast.Call) and ast.unparse(n.func) == "sys.exit"]
        self.assertEqual(len(exits), 1)
        self.assertEqual(ast.literal_eval(exits[0].args[0]), fx.REUSED_MESSAGE)

    def test_strings_verbatim(self):
        self.assertIn(fx.RETRY_LINE, self.src)
        self.assertIn(fx.REUSED_MESSAGE, self.src)

    def test_comment_phrases(self):
        marker = self.line_of("# 1. Send text")
        first = next(i for i, ln in enumerate(self.lines) if ".protect(" in ln)
        head = [ln for ln in self.lines[marker:first] if ln.lstrip().startswith("#")]
        for phrase in ("429 and 503", "one key per call", "refused connection",
                       "TLS handshake", "connect timeout", "pool timeout", "proxy error"):
            self.assertEqual(sum(phrase in ln for ln in head), 1, phrase)
        reused = next(i for i, ln in enumerate(self.lines) if "except IdempotencyKeyReusedError" in ln)
        block = [ln for ln in self.lines[reused + 1:reused + 4] if ln.lstrip().startswith("#")]
        self.assertEqual(
            sum("loses the first result" in ln and "keeps nothing" in ln for ln in block), 1)

    def test_markers_and_no_numbered_comments(self):
        markers = ["# 1. Send text", "# 2. Get badges back", "# 3. Call your model",
                   "# 4. Put real details back"]
        idx = [self.line_of(m) for m in markers]
        self.assertEqual(idx, sorted(idx))
        numbered = [ln for ln in self.lines if re.match(r"\s*#\s*\d", ln)]
        self.assertEqual(sorted(numbered), sorted(markers))
        # All API calls, both try blocks, the retry print and the 409 exit sit in step 1.
        for i, ln in enumerate(self.lines):
            if ".protect(" in ln or fx.RETRY_LINE in ln or fx.REUSED_MESSAGE in ln:
                self.assertTrue(idx[0] < i < idx[1], ln)

    def test_step_3_and_4(self):
        self.assertIn('call_model("Draft a short reply to this ticket:\\n" + result.text)', self.src)
        self.assertIn('print("Answer:", result.restore(answer))', self.src)


if __name__ == "__main__":
    unittest.main()
