"""A streaming OpenAI chat model for the guardrail tests. Stdlib only.

The CI mock (scripts/ci/mock/opami_mock.py) refuses ``stream: true``, so this
server answers streamed chat completions. Its answer names every placeholder
in the prompt, sent three characters per chunk, so placeholders are split
across chunks. ``server.requests`` keeps every request body it received.
"""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PLACEHOLDER = re.compile(r"\[[A-Z][A-Z0-9_]*_[1-9][0-9]*\]")


def answer_for(prompt: str) -> str:
    found = list(dict.fromkeys(PLACEHOLDER.findall(prompt)))
    return "We will follow up with " + ", ".join(found) + "."


class Handler(BaseHTTPRequestHandler):
    server: "StreamModelServer"

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        self.server.requests.append(body)
        prompt = "\n".join(
            m.get("content", "") for m in body.get("messages", []) if isinstance(m.get("content"), str)
        )
        answer = answer_for(prompt)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        pieces = [answer[i : i + 3] for i in range(0, len(answer), 3)]
        for n, piece in enumerate(pieces):
            last = n == len(pieces) - 1
            chunk = {
                "id": "chatcmpl-stream",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": body.get("model", "m"),
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": piece} if n == 0 else {"content": piece},
                        "finish_reason": "stop" if last else None,
                    }
                ],
            }
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, format: str, *args: Any) -> None:
        pass


class StreamModelServer(ThreadingHTTPServer):
    requests: list[Any]


def start(port: int = 0) -> StreamModelServer:
    server = StreamModelServer(("127.0.0.1", port), Handler)
    server.requests = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    import sys

    s = start(int(sys.argv[1]))
    print("listening", s.server_address[1], flush=True)
    threading.Event().wait()
