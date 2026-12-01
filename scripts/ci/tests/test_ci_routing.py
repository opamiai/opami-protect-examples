"""Tests for the CI routing hooks (TS-27 part 2): sitecustomize.py, mock-fetch.mjs, bin/curl."""

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CI = ROOT / "scripts" / "ci"
PRELOAD_PY = CI / "preload" / "python"
MOCK_FETCH = CI / "preload" / "node" / "mock-fetch.mjs"
CURL_BIN = CI / "bin"
ORIGIN = "https://api-protect.opami.ai"


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock_mod = _load("opami_mock", CI / "mock" / "opami_mock.py")


def _node_ok() -> bool:
    node = shutil.which("node")
    if node is None:
        return False
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout
        return int(out.strip().lstrip("v").split(".")[0]) >= 22
    except (OSError, ValueError):
        return False


NODE_OK = _node_ok()


def _requests_ok() -> bool:
    return subprocess.run(
        [sys.executable, "-c", "import requests"], capture_output=True
    ).returncode == 0


REQUESTS_OK = _requests_ok()


class RewriteUrlTest(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load("ci_sitecustomize", PRELOAD_PY / "sitecustomize.py")
        self.mock = "http://127.0.0.1:8787"

    def test_rewrites(self) -> None:
        self.assertEqual(
            self.mod.rewrite_url(ORIGIN + "/v1/detect?x=1&y=2", self.mock),
            self.mock + "/v1/detect?x=1&y=2",
        )
        self.assertEqual(self.mod.rewrite_url(ORIGIN, self.mock), self.mock)

    def test_untouched(self) -> None:
        for url in (
            "https://api-protect.opami.ai.evil.example/v1/detect",
            "http://api-protect.opami.ai/v1/detect",
            "https://api.openai.com/v1/chat/completions",
            "https://evil.example/https://api-protect.opami.ai/v1/detect",
            "",
        ):
            self.assertEqual(self.mod.rewrite_url(url, self.mock), url)


class MockCase(unittest.TestCase):
    def setUp(self) -> None:
        self.server = mock_mod.make_server(0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def detect_calls(self) -> list[dict[str, Any]]:
        return [
            r for r in self.server.requests
            if r["method"] == "POST" and r["path"] == "/v1/detect"
        ]

    def check_raw_http(self, proc: "subprocess.CompletedProcess[str]") -> None:
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # The answer is multi-line: everything after the "Answer:" line start.
        self.assertEqual(sum(ln.startswith("Answer:") for ln in proc.stdout.splitlines()), 1)
        answer = proc.stdout[proc.stdout.index("\nAnswer:") + 1 :]
        self.assertIn("Ana Silva", answer)
        self.assertIsNone(re.search(r"\[[A-Z_]+_\d+\]", answer))
        calls = self.detect_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["body"]["output"], "placeholders")


class NodeCase(MockCase):
    def setUp(self) -> None:
        if not NODE_OK:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("node >= 22 is required in CI")
            self.skipTest("node >= 22 not available")
        super().setUp()

    def test_end_to_end(self) -> None:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "OPAMI_API_KEY": "dummy",
            "OPAMI_CI_MOCK_URL": self.base,
        }
        proc = subprocess.run(
            ["node", "--import", str(MOCK_FETCH.resolve()), str(ROOT / "js" / "raw-http.mjs")],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.check_raw_http(proc)

    def test_unset_leaves_fetch(self) -> None:
        env = {"PATH": os.environ.get("PATH", "")}
        code = (
            "const before = globalThis.fetch;"
            f"await import({json.dumps(MOCK_FETCH.resolve().as_uri())});"
            "console.log(before === globalThis.fetch);"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", code],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.stdout.strip(), "true", proc.stderr)

    def test_url_and_request_inputs(self) -> None:
        env = {"PATH": os.environ.get("PATH", ""), "OPAMI_CI_MOCK_URL": self.base}
        code = (
            f"await import({json.dumps(MOCK_FETCH.resolve().as_uri())});"
            f"const u = '{ORIGIN}/v1/detect';"
            "const body = JSON.stringify({model:'protect-v1', text:'Ana Silva'});"
            "const init = {method:'POST', body, signal: AbortSignal.timeout(10000)};"
            "const a = await fetch(new URL(u), init);"
            "const b = await fetch(new Request(u, {method:'POST', body}));"
            "console.log(a.status);"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", code],
            env=env, capture_output=True, text=True, timeout=30,
        )
        # A Request body is streamed (no Content-Length), which the mock does not
        # read, so only the routing is checked for it, not the status.
        self.assertEqual(proc.stdout.strip(), "200", proc.stderr)
        self.assertEqual(len(self.detect_calls()), 2)


class CurlCase(MockCase):
    def run_wrapper(
        self, args: list[str], mock: str | None, fake: bool = True
    ) -> "subprocess.CompletedProcess[str]":
        with tempfile.TemporaryDirectory() as tmp:
            path = str(CURL_BIN)
            if fake:
                fake_curl = Path(tmp) / "curl"
                fake_curl.write_text('#!/bin/sh\nfor a in "$@"; do echo "$a"; done\n')
                fake_curl.chmod(0o755)
                path += os.pathsep + tmp
            env = {"PATH": path}
            if mock is not None:
                env["OPAMI_CI_MOCK_URL"] = mock
            return subprocess.run(
                ["/bin/bash", str(CURL_BIN / "curl"), *args],
                env=env, capture_output=True, text=True, timeout=30,
            )

    def test_executable_bit(self) -> None:
        self.assertTrue((CURL_BIN / "curl").stat().st_mode & stat.S_IXUSR)

    def test_rewrites_args(self) -> None:
        args = [ORIGIN + "/v1/detect?a=1", "-H", "X: " + ORIGIN, "http://api-protect.opami.ai/x",
                ORIGIN + ".evil.example/v1"]
        proc = self.run_wrapper(args, "http://127.0.0.1:9")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout.splitlines(),
            ["http://127.0.0.1:9/v1/detect?a=1", "-H", "X: " + ORIGIN,
             "http://api-protect.opami.ai/x", ORIGIN + ".evil.example/v1"],
        )

    def test_unset_unchanged(self) -> None:
        proc = self.run_wrapper([ORIGIN + "/v1/detect"], None)
        self.assertEqual(proc.stdout.splitlines(), [ORIGIN + "/v1/detect"])

    def test_zero_args(self) -> None:
        proc = self.run_wrapper([], "http://127.0.0.1:9")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_no_real_curl(self) -> None:
        proc = self.run_wrapper([ORIGIN], None, fake=False)
        self.assertEqual(proc.returncode, 127)
        self.assertIn("ci curl wrapper: no real curl on PATH", proc.stderr)

    def test_end_to_end(self) -> None:
        if shutil.which("curl") is None:
            self.skipTest("curl not available")
        env = {
            "PATH": str(CURL_BIN) + os.pathsep + os.environ.get("PATH", ""),
            "OPAMI_API_KEY": "dummy",
            "OPAMI_CI_MOCK_URL": self.base,
        }
        proc = subprocess.run(
            ["bash", str(ROOT / "curl" / "detect.sh")],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertTrue(lines)
        for ln in lines:
            self.assertIsInstance(json.loads(ln)["detections"], list)
        self.assertEqual(len(self.detect_calls()), 2)


class PythonCase(MockCase):
    def test_end_to_end(self) -> None:
        if not REQUESTS_OK:
            self.skipTest("requests not installed")
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(PRELOAD_PY),
            "OPAMI_API_KEY": "dummy",
            "OPAMI_CI_MOCK_URL": self.base,
        }
        proc = subprocess.run(
            [sys.executable, str(ROOT / "python" / "raw_http.py")],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.check_raw_http(proc)


class PythonStubTest(unittest.TestCase):
    CODE = (
        "import requests\n"
        "class R:\n"
        "    url = 'https://api-protect.opami.ai/v1/detect?x=1'\n"
        "print(requests.Session().send(R()))\n"
    )

    def run_py(self, code: str, mock: str | None) -> "subprocess.CompletedProcess[str]":
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "requests"
            stub.mkdir()
            (stub / "__init__.py").write_text(
                "class Session:\n    def send(self, request, **kw):\n        return request.url\n"
            )
            env = {
                "PATH": os.environ.get("PATH", ""),
                "PYTHONPATH": os.pathsep.join([str(PRELOAD_PY), tmp]),
            }
            if mock is not None:
                env["OPAMI_CI_MOCK_URL"] = mock
            check = (
                "import requests, sys\n"
                f"assert requests.__file__.startswith({tmp!r}), requests.__file__\n"
            )
            return subprocess.run(
                [sys.executable, "-c", check + code],
                env=env, capture_output=True, text=True, timeout=30,
            )

    def test_rewritten(self) -> None:
        proc = self.run_py(self.CODE, "http://127.0.0.1:8787")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "http://127.0.0.1:8787/v1/detect?x=1")

    def test_unset(self) -> None:
        proc = self.run_py(self.CODE, None)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "https://api-protect.opami.ai/v1/detect?x=1")

    def test_import_is_silent(self) -> None:
        proc = self.run_py("", "http://127.0.0.1:8787")
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
