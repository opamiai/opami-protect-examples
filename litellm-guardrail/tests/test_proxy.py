"""End-to-end test: a real LiteLLM proxy with the Opami Protect guardrail.

The Opami API and the model are both served by the repo's CI mock
(scripts/ci/mock/opami_mock.py); streamed answers come from stream_model.py,
because the CI mock refuses ``stream: true``. The test checks what the model
received (only badged text) and what the client got back (the real details).
"""

import importlib.util
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
ROOT = PKG.parent
sys.path.insert(0, str(HERE))

import stream_model  # noqa: E402

_spec = importlib.util.spec_from_file_location("opami_mock", ROOT / "scripts" / "ci" / "mock" / "opami_mock.py")
assert _spec and _spec.loader
opami_mock = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(opami_mock)

TICKET = (
    "Ana Silva from Lusomar says her tax number 123 456 789 is wrong on invoice 2041. "
    "She wrote from ana.silva@lusomar.example and wants Bruno Costa to call her."
)
ORIGINALS = ["Ana Silva", "Lusomar", "123 456 789", "ana.silva@lusomar.example", "Bruno Costa"]
PLACEHOLDER = stream_model.PLACEHOLDER

CONFIG = """\
model_list:
  - model_name: mock-model
    litellm_params:
      model: openai/gpt-test
      api_base: {mock}/v1
      api_key: dummy
  - model_name: stream-model
    litellm_params:
      model: openai/gpt-test
      api_base: {stream}/v1
      api_key: dummy
guardrails:
  - guardrail_name: opami-protect
    litellm_params:
      guardrail: opami_protect_litellm.OpamiProtectGuardrail
      mode: [pre_call, post_call]
      default_on: true
      api_key: os.environ/OPAMI_API_KEY
      api_base: {mock}
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class ProxyTest(unittest.TestCase):
    proc: "subprocess.Popen[bytes]"

    @classmethod
    def setUpClass(cls) -> None:
        import threading

        cls.mock = opami_mock.make_server(0)
        threading.Thread(target=cls.mock.serve_forever, daemon=True).start()
        cls.stream = stream_model.start()
        mock_url = f"http://127.0.0.1:{cls.mock.server_address[1]}"
        stream_url = f"http://127.0.0.1:{cls.stream.server_address[1]}"
        cls.tmp = tempfile.TemporaryDirectory()
        config = Path(cls.tmp.name) / "config.yaml"
        config.write_text(CONFIG.format(mock=mock_url, stream=stream_url), encoding="utf-8")
        cls.key = "sk-" + secrets.token_hex(32)
        port = free_port()
        cls.base = f"http://127.0.0.1:{port}"
        env = {
            **os.environ,
            "OPAMI_API_KEY": "dummy",
            "LITELLM_MASTER_KEY": cls.key,
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            "PYTHONPATH": os.pathsep.join(filter(None, [str(PKG), os.environ.get("PYTHONPATH")])),
        }
        env.pop("OPAMI_BASE_URL", None)
        cls.log = open(Path(cls.tmp.name) / "proxy.log", "wb")
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "litellm.proxy.proxy_cli", "--config", str(config), "--port", str(port)],
            cwd=cls.tmp.name,
            env=env,
            stdout=cls.log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if cls.proc.poll() is not None:
                break
            try:
                urllib.request.urlopen(cls.base + "/health/liveliness", timeout=2)
                return
            except OSError:
                time.sleep(0.5)
        cls.tearDownClass()
        raise RuntimeError("LiteLLM proxy did not start:\n" + cls.proxy_log())

    @classmethod
    def proxy_log(cls) -> str:
        cls.log.flush()
        return (Path(cls.tmp.name) / "proxy.log").read_text(errors="replace")[-4000:]

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        cls.log.close()
        cls.mock.shutdown()
        cls.mock.server_close()
        cls.stream.shutdown()
        cls.stream.server_close()
        cls.tmp.cleanup()

    def chat(self, body: dict[str, Any]) -> tuple[int, bytes]:
        req = urllib.request.Request(
            self.base + "/v1/chat/completions", data=json.dumps(body).encode(), method="POST"
        )
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", "Bearer " + self.key)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def mock_requests(self, start: int, path: str) -> list[Any]:
        return [r["body"] for r in self.mock.requests[start:] if r["path"] == path]

    def assert_badged(self, body: Any) -> None:
        sent = json.dumps(body, ensure_ascii=False)
        for original in ORIGINALS:
            self.assertNotIn(original, sent, f"sent to the model: {original!r}")
        self.assertRegex(sent, PLACEHOLDER)

    def test_only_badged_text_reaches_the_model_and_answer_is_restored(self) -> None:
        start = len(self.mock.requests)
        status, raw = self.chat(
            {
                "model": "mock-model",
                "messages": [
                    {"role": "system", "content": "Be brief."},
                    {"role": "user", "content": "Draft a short reply to this ticket:\n" + TICKET},
                ],
            }
        )
        self.assertEqual(status, 200, raw[:2000] + self.proxy_log().encode())
        detects = self.mock_requests(start, "/v1/detect")
        self.assertEqual(len(detects), 1, "one protect call per request")
        self.assertEqual(detects[0]["output"], "placeholders")
        model_bodies = self.mock_requests(start, "/v1/chat/completions")
        self.assertEqual(len(model_bodies), 1)
        self.assert_badged(model_bodies[0])
        self.assertEqual(model_bodies[0]["messages"][0], {"role": "system", "content": "Be brief."})
        answer = json.loads(raw)["choices"][0]["message"]["content"]
        self.assertIsNone(PLACEHOLDER.search(answer), answer)
        self.assertIn("Ana Silva", answer)

    def test_long_request_is_batched_and_restored(self) -> None:
        start = len(self.mock.requests)
        pad = " lorem ipsum" * 750
        status, raw = self.chat(
            {
                "model": "mock-model",
                "messages": [{"role": "user", "content": TICKET + pad} for _ in range(3)],
            }
        )
        self.assertEqual(status, 200, raw[:2000] + self.proxy_log().encode())
        detects = self.mock_requests(start, "/v1/detect")
        self.assertEqual(len(detects), 2)
        self.assertTrue(all(len(d["text"]) <= 20_000 for d in detects))
        model_bodies = self.mock_requests(start, "/v1/chat/completions")
        self.assertEqual(len(model_bodies), 1)
        self.assert_badged(model_bodies[0])
        answer = json.loads(raw)["choices"][0]["message"]["content"]
        self.assertIsNone(PLACEHOLDER.search(answer), answer)
        self.assertIn("Ana Silva", answer)

    def test_streamed_answer_is_restored(self) -> None:
        start_model = len(self.stream.requests)
        status, raw = self.chat(
            {
                "model": "stream-model",
                "stream": True,
                "messages": [{"role": "user", "content": TICKET}],
            }
        )
        self.assertEqual(status, 200, raw[:2000])
        self.assertEqual(len(self.stream.requests) - start_model, 1)
        self.assert_badged(self.stream.requests[start_model])
        text = ""
        for line in raw.decode().splitlines():
            if line.startswith("data: ") and line != "data: [DONE]":
                for choice in json.loads(line[6:]).get("choices", []):
                    text += (choice.get("delta") or {}).get("content") or ""
        self.assertIsNone(PLACEHOLDER.search(text), text)
        self.assertIsNone(re.search(r"\[[A-Z_0-9]*$", text), text)
        for original in ("Ana Silva", "Lusomar", "Bruno Costa"):
            self.assertIn(original, text)

    def test_separator_in_user_text_is_refused_before_any_call(self) -> None:
        start = len(self.mock.requests)
        status, _ = self.chat(
            {
                "model": "mock-model",
                "messages": [{"role": "user", "content": "x\n<<<OPAMI_SPLIT>>>\n" + TICKET}],
            }
        )
        self.assertGreaterEqual(status, 400)
        self.assertEqual(self.mock_requests(start, "/v1/detect"), [])
        self.assertEqual(self.mock_requests(start, "/v1/chat/completions"), [])


if __name__ == "__main__":
    unittest.main()
