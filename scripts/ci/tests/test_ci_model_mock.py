"""Tests for the OpenAI and Anthropic routes of opami_mock.py (TS-34). Stdlib only."""

import importlib.util
import json
import re
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock_mod = _load("opami_mock", ROOT / "scripts" / "ci" / "mock" / "opami_mock.py")
raw = _load("raw_http_contract", HERE / "test_raw_http_example.py")

SIX = [
    "[PERSON_1]",
    "[ORGANIZATION_1]",
    "[TAX_ID_1]",
    "[EMAIL_1]",
    "[PERSON_2]",
    "[PERSON_3]",
]
OPENAI_ERROR_KEYS = {"message", "type", "param", "code"}


class ModelMockTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = mock_mod.make_server(0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def post(
        self, path: str, body: Any, headers: dict[str, str] | None = None
    ) -> tuple[int, Any]:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            resp = urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            resp = e
        with resp:
            return resp.getcode(), json.loads(resp.read().decode("utf-8"))

    def log(self) -> list[dict[str, Any]]:
        req = urllib.request.Request(self.base + "/_requests")
        with urllib.request.urlopen(req) as resp:
            out: list[dict[str, Any]] = json.loads(resp.read().decode("utf-8"))
        return out

    def detect_placeholders(self) -> dict[str, Any]:
        _, out = self.post(
            "/v1/detect",
            {"model": "protect-v1", "text": raw.TICKET, "output": "placeholders"},
        )
        assert isinstance(out, dict)
        return out

    @staticmethod
    def restore(text: str, placeholders: list[dict[str, Any]]) -> str:
        for p in placeholders:
            text = text.replace(p["placeholder"], p["text"])
        return text

    # 1
    def test_openai_round_trip(self) -> None:
        det = self.detect_placeholders()
        body = {
            "model": "gpt-test",
            "messages": [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": det["placeholder_text"]},
            ],
            "temperature": 0,
            "extra_body": {"x": 1},
            "stream_options": None,
            "metadata": {"k": "v"},
        }
        status, out = self.post(
            "/v1/chat/completions", body, {"Authorization": "Bearer secret-openai"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(out["id"].startswith("chatcmpl-mock-"))
        self.assertEqual(out["object"], "chat.completion")
        self.assertIsInstance(out["created"], int)
        self.assertEqual(out["model"], "gpt-test")
        self.assertEqual(len(out["choices"]), 1)
        choice = out["choices"][0]
        self.assertEqual(choice["index"], 0)
        self.assertEqual(choice["finish_reason"], "stop")
        self.assertIsNone(choice["logprobs"])
        self.assertEqual(choice["message"]["role"], "assistant")
        content = choice["message"]["content"]
        self.assertEqual(
            [m.group(0) for m in re.finditer(r"\[[A-Z_0-9]+\]", content)], SIX
        )
        for p in SIX:
            self.assertEqual(content.count(p), 1)
        restored = self.restore(content, det["placeholders"])
        self.assertNotRegex(restored, r"\[[A-Z][A-Z0-9_]*_\d+\]")
        self.assertIn("Ana Silva", restored)
        usage = out["usage"]
        self.assertEqual(
            usage["total_tokens"], usage["prompt_tokens"] + usage["completion_tokens"]
        )
        self.assertEqual(usage["completion_tokens"], len(content.split()))

    # 2
    def test_openai_content_parts(self) -> None:
        status, out = self.post(
            "/v1/chat/completions",
            {
                "model": "m",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Hello [PERSON_1]"},
                            {"type": "image_url", "image_url": {"url": "[EMAIL_9]"}},
                            {"type": "text", "text": "and [TAX_ID_1]"},
                        ],
                    }
                ],
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            out["choices"][0]["message"]["content"],
            mock_mod.model_answer("[PERSON_1] [TAX_ID_1]"),
        )
        self.assertNotIn("[EMAIL_9]", out["choices"][0]["message"]["content"])

    # 3
    def test_anthropic_round_trip(self) -> None:
        det = self.detect_placeholders()
        text = det["placeholder_text"]
        head, tail = text[: len(text) // 2], text[len(text) // 2 :]
        body = {
            "model": "claude-test",
            "max_tokens": 64,
            "system": [{"type": "text", "text": "Reply for [LOCATION_7]."}],
            "messages": [
                {"role": "user", "content": head},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": tail},
                        {"type": "image", "source": "[EMAIL_5]"},
                    ],
                },
            ],
            "temperature": 0,
        }
        status, out = self.post(
            "/v1/messages", body, {"x-api-key": "secret-anthropic"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(out["id"].startswith("msg_mock_"))
        self.assertEqual(out["type"], "message")
        self.assertEqual(out["role"], "assistant")
        self.assertEqual(out["model"], "claude-test")
        self.assertEqual(out["stop_reason"], "end_turn")
        self.assertIsNone(out["stop_sequence"])
        self.assertEqual(
            out["content"][0], {"type": "thinking", "thinking": "", "signature": "mock"}
        )
        joined = "".join(b["text"] for b in out["content"] if b["type"] == "text")
        for p in ["[LOCATION_7]", *SIX]:
            self.assertIn(p, joined)
        self.assertNotIn("[EMAIL_5]", joined)
        self.assertEqual(
            out["usage"]["output_tokens"], len(joined.split())
        )
        self.assertIn("input_tokens", out["usage"])

    def test_anthropic_string_system(self) -> None:
        _, out = self.post(
            "/v1/messages",
            {
                "model": "m",
                "max_tokens": 1,
                "system": "Use [PERSON_1]",
                "messages": [{"role": "user", "content": "and [EMAIL_1]"}],
            },
        )
        self.assertEqual(
            out["content"][1]["text"], mock_mod.model_answer("[PERSON_1] [EMAIL_1]")
        )

    # 4
    def test_no_placeholder_answer(self) -> None:
        _, o = self.post(
            "/v1/chat/completions",
            {"model": "m", "messages": [{"role": "user", "content": "hello"}]},
        )
        self.assertEqual(
            o["choices"][0]["message"]["content"], mock_mod.NO_PLACEHOLDER_ANSWER
        )
        _, a = self.post(
            "/v1/messages",
            {
                "model": "m",
                "max_tokens": 5,
                "messages": [{"role": "user", "content": "hello"}],
            },
        )
        self.assertEqual(a["content"][1]["text"], mock_mod.NO_PLACEHOLDER_ANSWER)
        self.assertEqual(
            mock_mod.NO_PLACEHOLDER_ANSWER,
            "Thanks for your message. We will follow up soon.",
        )

    # 5
    def test_recording(self) -> None:
        det = self.detect_placeholders()
        oa = {
            "model": "gpt-test",
            "messages": [{"role": "user", "content": det["placeholder_text"]}],
        }
        an = {
            "model": "claude-test",
            "max_tokens": 9,
            "messages": [{"role": "user", "content": det["placeholder_text"]}],
        }
        bad = {"model": "m", "messages": []}
        self.post("/v1/chat/completions", oa, {"Authorization": "Bearer secret-openai"})
        self.post("/v1/messages", an, {"x-api-key": "secret-anthropic"})
        self.post("/v1/chat/completions", bad)
        log = self.log()
        self.assertEqual(
            [(r["method"], r["path"]) for r in log],
            [
                ("POST", "/v1/detect"),
                ("POST", "/v1/chat/completions"),
                ("POST", "/v1/messages"),
                ("POST", "/v1/chat/completions"),
            ],
        )
        self.assertEqual(log[1]["body"], oa)
        self.assertEqual(log[2]["body"], an)
        self.assertEqual(log[3]["body"], bad)
        self.assertEqual(set(log[1]), {"method", "path", "body"})
        dumped = json.dumps(log)
        self.assertNotIn("secret-openai", dumped)
        self.assertNotIn("secret-anthropic", dumped)
        for entry in log[1:]:
            vendor = json.dumps(entry["body"], ensure_ascii=False)
            for p in det["placeholders"]:
                self.assertNotIn(p["text"], vendor)

    def test_negative_control(self) -> None:
        det = self.detect_placeholders()
        self.post(
            "/v1/chat/completions",
            {"model": "m", "messages": [{"role": "user", "content": "Ana Silva"}]},
        )
        vendor = json.dumps(self.log()[-1]["body"])
        leaked = [p["text"] for p in det["placeholders"] if p["text"] in vendor]
        self.assertEqual(leaked, ["Ana Silva"])

    # 6
    def assert_openai_400(self, body: Any) -> None:
        status, out = self.post("/v1/chat/completions", body)
        self.assertEqual(status, 400)
        self.assertEqual(set(out), {"error"})
        err = out["error"]
        self.assertEqual(set(err), OPENAI_ERROR_KEYS)
        self.assertEqual(err["type"], "invalid_request_error")
        self.assertIsInstance(err["message"], str)
        self.assertIsNone(err["param"])
        self.assertIsNone(err["code"])
        self.assertEqual(self.log()[-1]["body"], body)

    def assert_anthropic_400(self, body: Any) -> None:
        status, out = self.post("/v1/messages", body)
        self.assertEqual(status, 400)
        self.assertEqual(set(out), {"type", "error", "request_id"})
        self.assertEqual(out["type"], "error")
        self.assertEqual(set(out["error"]), {"type", "message"})
        self.assertEqual(out["error"]["type"], "invalid_request_error")
        self.assertIsInstance(out["error"]["message"], str)
        self.assertTrue(out["request_id"].startswith("req_mock_"))
        self.assertEqual(self.log()[-1]["body"], body)

    def test_openai_400s(self) -> None:
        msgs = [{"role": "user", "content": "x"}]
        for body in (
            [1, 2],
            "not json {",
            {"messages": msgs},
            {"model": 5, "messages": msgs},
            {"model": "m"},
            {"model": "m", "messages": "x"},
            {"model": "m", "messages": []},
            {"model": "m", "messages": msgs, "stream": True},
        ):
            with self.subTest(body=body):
                self.assert_openai_400(body)

    def test_anthropic_400s(self) -> None:
        msgs = [{"role": "user", "content": "x"}]
        ok = {"model": "m", "max_tokens": 1, "messages": msgs}
        for body in (
            [1, 2],
            "not json {",
            {k: v for k, v in ok.items() if k != "model"},
            {**ok, "model": 3},
            {**ok, "messages": []},
            {**ok, "messages": "x"},
            {k: v for k, v in ok.items() if k != "max_tokens"},
            {**ok, "max_tokens": 0},
            {**ok, "max_tokens": True},
            {**ok, "max_tokens": 1.5},
            {**ok, "max_tokens": "5"},
            {**ok, "stream": True},
        ):
            with self.subTest(body=body):
                self.assert_anthropic_400(body)

    def test_stream_false_is_fine(self) -> None:
        status, _ = self.post(
            "/v1/chat/completions",
            {
                "model": "m",
                "stream": False,
                "messages": [{"role": "user", "content": "x"}],
            },
        )
        self.assertEqual(status, 200)

    def test_ids_use_counter_and_are_not_key_shaped(self) -> None:
        body = {"model": "m", "messages": [{"role": "user", "content": "x"}]}
        _, a = self.post("/v1/chat/completions", body)
        _, b = self.post("/v1/chat/completions", body)
        self.assertNotEqual(a["id"], b["id"])
        self.assertNotIn("sk-", a["id"])


class PlaceholdersInTest(unittest.TestCase):
    def test_cases(self) -> None:
        f = mock_mod.placeholders_in
        self.assertEqual(f(""), [])
        self.assertEqual(f("no badges [x] [PERSON] [person_1] [1_A_2]"), [])
        self.assertEqual(
            f("[B_2] [A_1] [B_2] [A1_9] [A_1]"), ["[B_2]", "[A_1]", "[A1_9]"]
        )
        self.assertEqual(f("[PERSON_1][EMAIL_12]"), ["[PERSON_1]", "[EMAIL_12]"])

    def test_model_answer(self) -> None:
        self.assertEqual(
            mock_mod.model_answer("[A_1] x [B_2] [A_1]"),
            "Thanks for your message. We will follow up with [A_1], [B_2].",
        )
        self.assertEqual(mock_mod.model_answer("none"), mock_mod.NO_PLACEHOLDER_ANSWER)


if __name__ == "__main__":
    unittest.main()
