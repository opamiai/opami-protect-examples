"""Contract test for js/mcp-client.mjs (TS-66 section 2, T-119).

Runs the real example under Node with only a resolve hook that maps the MCP SDK
client modules and the pinned server entry to fixtures. No network, no
js/node_modules. The run against the real pinned server is the examples-node CI step.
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
EXAMPLE = ROOT / "js" / "mcp-client.mjs"
REGISTER = Path(__file__).resolve().parent / "fixtures" / "mcp_client_js" / "register.mjs"
KEY_MESSAGE = "Set OPAMI_API_KEY first"
SERVER_SUFFIX = "opami-protect-mcp/dist/index.js"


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

    def tool_calls(self, name: str) -> list[dict[str, Any]]:
        return [r["args"][0] for r in self.calls("callTool") if r["args"][0]["name"] == name]


def run_example(
    key: str | None = "dummy",
    fail_tool: str | None = None,
    extra_env: dict[str, str] | None = None,
) -> Run:
    env = {k: v for k, v in os.environ.items() if k not in ("NODE_OPTIONS", "OPAMI_API_KEY")}
    if extra_env:
        env.update(extra_env)
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "record.jsonl"
        env["FAKE_RECORD"] = str(record)
        env["FAKE_PROTECT_RESULT"] = json.dumps(
            {"text": fx.PLACEHOLDER_TEXT, "placeholders": fx.PLACEHOLDERS}
        )
        if fail_tool is not None:
            env["FAKE_FAIL_TOOL"] = fail_tool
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
    def test_1_transport(self) -> None:
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        transports = run.calls("StdioClientTransport")
        self.assertEqual(len(transports), 1)
        options = transports[0]["args"][0]
        self.assertEqual(Path(options["command"]).stem, "node")
        self.assertEqual(len(options["args"]), 1)
        self.assertTrue(options["args"][0].endswith(SERVER_SUFFIX), options["args"])
        self.assertEqual(options["env"]["OPAMI_API_KEY"], "dummy")

    def test_1b_only_opami_env(self) -> None:
        run = run_example(
            extra_env={
                "OPENAI_API_KEY": "dummy-openai",
                "ANTHROPIC_API_KEY": "dummy-anthropic",
                "NOT_OPAMI_SECRET": "dummy-secret",
                "OPAMI_BASE_URL": "http://127.0.0.1:1",
            }
        )
        self.assertEqual(run.code, 0, run.stderr)
        env = run.calls("StdioClientTransport")[0]["args"][0]["env"]
        self.assertEqual(env["OPAMI_API_KEY"], "dummy")
        self.assertIn("OPAMI_BASE_URL", env)
        self.assertTrue(all(k.startswith("OPAMI_") for k in env), sorted(env))

    def test_2_calls(self) -> None:
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        protects = run.tool_calls("protect_text")
        self.assertEqual(len(protects), 1)
        self.assertEqual(protects[0]["arguments"], {"text": fx.TICKET})
        restores = run.tool_calls("restore_text")
        self.assertEqual(len(restores), 1)
        self.assertEqual(restores[0]["arguments"]["map_id"], "map-1")
        self.assertEqual(restores[0]["arguments"]["text"], fx.STAND_IN_SENTENCE + fx.PLACEHOLDER_TEXT)
        order = [r["args"][0]["name"] for r in run.calls("callTool")]
        self.assertEqual(order, ["protect_text", "restore_text"])
        self.assertEqual([r["call"] for r in run.records][-1], "close")

    def test_3_printed_output(self) -> None:
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        sent, _, answer = run.stdout.partition("\nAnswer:")
        self.assertTrue(sent.startswith("Sent to the model:"), run.stdout)
        for _, value in fx.HIDDEN:
            self.assertNotIn(value, sent)
        self.assertIn("Ana Silva", answer)
        self.assertIsNone(re.search(fx.TOKEN_RE, answer))

    def test_4_protect_error(self) -> None:
        run = run_example(fail_tool="protect_text")
        self.assertEqual(run.code, 1)
        self.assertEqual(run.stderr.removesuffix("\n"), "fake tool failure: protect_text")
        self.assertNotIn("Answer:", run.stdout)
        self.assertEqual(run.tool_calls("restore_text"), [])
        self.assertEqual(len(run.calls("close")), 1)

    def test_5_restore_error(self) -> None:
        run = run_example(fail_tool="restore_text")
        self.assertEqual(run.code, 1)
        self.assertEqual(run.stderr.removesuffix("\n"), "fake tool failure: restore_text")
        self.assertNotIn("Answer:", run.stdout)
        self.assertEqual(len(run.calls("close")), 1)

    def test_6_missing_or_empty_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example(key=key)
                self.assertNotEqual(run.code, 0)
                self.assertIn(KEY_MESSAGE, run.stderr)
                self.assertEqual(run.stdout, "")
                self.assertEqual(run.records, [])


class SourceContractTest(unittest.TestCase):
    def test_source(self) -> None:
        source = EXAMPLE.read_text(encoding="utf-8")
        lines = source.splitlines()
        self.assertLess(len(lines), 60)
        self.assertIn("pseudonymisation", "\n".join(lines[:5]))
        self.assertIn("https://github.com/opamiai/opami-protect-mcp", "\n".join(lines[:6]))
        self.assertIsNone(re.search(r"\bnpx\b", source))
        self.assertNotIn("OPAMI_BASE_URL", source)
        self.assertNotIn("—", source)


if __name__ == "__main__":
    unittest.main()
