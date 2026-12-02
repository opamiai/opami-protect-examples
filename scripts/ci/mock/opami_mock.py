"""Local mock of the Opami Protect API for CI (TS-27 part 1). Stdlib only.

Serves `POST /v1/detect`, `GET /health` and `GET /_requests` on 127.0.0.1.
Routing goes through the module-level `ROUTES` table keyed by (method, path);
each handler returns `(status, headers, body)`.

TS-33 error scenarios (`POST /v1/detect` only; model routes, /health and
/_requests never see them). `SCENARIOS` names: unauthorized, rate_limited,
dropped_connection, text_too_long, unknown_category, insufficient_credit,
idempotency_key_reused, model_busy. Pick one with `--scenario NAME --count N`
or `make_server(port, scenario, count)`, or at run time with
`POST /_scenario {"scenario": NAME | null, "count": N}` (not recorded in
`/_requests`). Count rule: the first `count` detect calls the scenario answers
get its error (default 3), then 200, whatever the Idempotency-Key. Setting a
scenario again resets the count. Before-validation scenarios answer even a bad
body; after-validation ones let a bad body get 400 first, without using up the
count. `dropped_connection` records the request, then closes the socket and
writes no bytes.

TS-34 model mocks (same server, same port):
  POST /v1/chat/completions  OpenAI chat shape
  POST /v1/messages          Anthropic messages shape
Their answer names every placeholder found in the prompt. CI points the
libraries at them with:
  OPENAI_BASE_URL=http://127.0.0.1:8787/v1
  ANTHROPIC_BASE_URL=http://127.0.0.1:8787   (no /v1)
Every call, 400s included, is recorded in `/_requests`. Handlers never read
or store headers.

`detect` drops detections whose type equals, or starts with, a string entry of
`exclude` plus "." (other entries are ignored). `output: "replace"` adds
`replaced_text` and `replacements` built from the fixed `FAKES` table.

Usage: python3 scripts/ci/mock/opami_mock.py [--port 8787]
"""

import argparse
import itertools
import json
import re
import socket
import threading
import time
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

HOST = "127.0.0.1"
DEFAULT_COUNT = 3

# name -> status (0 = drop), code, message, Retry-After sent, after validation.
SCENARIOS: dict[str, dict[str, Any]] = {
    "unauthorized": {
        "status": 401,
        "code": "unauthorized",
        "message": "Missing or invalid credentials.",
        "retry_after": False,
        "after": False,
    },
    "rate_limited": {
        "status": 429,
        "code": "rate_limited",
        "message": "Too many requests. Slow down and retry shortly.",
        "retry_after": True,
        "after": False,
    },
    "dropped_connection": {
        "status": 0,
        "code": "dropped_connection",
        "message": "",
        "retry_after": False,
        "after": False,
    },
    "text_too_long": {
        "status": 413,
        "code": "text_too_long",
        "message": "The text is over the character limit (counted in Unicode code points).",
        "retry_after": False,
        "after": True,
    },
    "unknown_category": {
        "status": 400,
        "code": "unknown_category",
        "message": (
            'An "exclude" entry is not a category, sub-category or type of this '
            'model. Entry: "{entry}".'
        ),
        "retry_after": False,
        "after": True,
    },
    "insufficient_credit": {
        "status": 402,
        "code": "insufficient_credit",
        "message": "The available credit cannot cover this request. Add credit and retry.",
        "retry_after": False,
        "after": True,
    },
    "idempotency_key_reused": {
        "status": 409,
        "code": "idempotency_key_reused",
        "message": (
            "This Idempotency-Key was already used in the last 24 hours. "
            "Use a new key for a new request."
        ),
        "retry_after": False,
        "after": True,
    },
    "model_busy": {
        "status": 429,
        "code": "model_busy",
        "message": "The model is busy. Nothing was charged. Retry after the time in Retry-After.",
        "retry_after": True,
        "after": True,
    },
}

# text -> (type, entity_id, label). Ana and Ana Silva are the same entity.
ENTITIES: dict[str, tuple[str, str, str]] = {
    "Ana Silva": ("person.name.full", "person.name#1", "PERSON"),
    "Ana": ("person.name.first", "person.name#1", "PERSON"),
    "Lusomar": ("organization", "organization#1", "ORGANIZATION"),
    "123 456 789": ("id.tax", "tax_id#1", "TAX_ID"),
    "ana.silva@lusomar.example": ("contact.email", "email#1", "EMAIL"),
    "Bruno Costa": ("person.name.full", "person.name#2", "PERSON"),
    "Marta Reis": ("person.name.full", "person.name#3", "PERSON"),
    "Zoë Müller": ("person.name.full", "person.name#4", "PERSON"),
    "zoe@example.com": ("contact.email", "email#2", "EMAIL"),
}
# text -> fixed fake used by output "replace" (TS-48).
FAKES: dict[str, str] = {
    "Ana Silva": "Joana Pires",
    "Ana": "Joana",
    "Lusomar": "Marisol",
    "123 456 789": "987 654 321",
    "ana.silva@lusomar.example": "joana.pires@marisol.example",
    "Bruno Costa": "Rui Lopes",
    "Marta Reis": "Inês Moura",
    "Zoë Müller": "Lena Weber",
    "zoe@example.com": "lena@example.com",
}
_PATTERN = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(k) for k in sorted(ENTITIES, key=len, reverse=True))
    + r")(?!\w)"
)

Response = tuple[int, dict[str, str], Any]
Handler = Callable[["MockServer", dict[str, Any]], Response]


class MockServer(ThreadingHTTPServer):
    requests: list[dict[str, Any]]
    counter: "itertools.count[int]"
    scenario: str | None
    count: int
    remaining: int
    lock: threading.Lock


def _error(
    server: MockServer,
    status: int,
    code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> Response:
    request_id = f"req_mock_{next(server.counter)}"
    return (
        status,
        {**(headers or {}), "x-request-id": request_id},
        {"error": {"code": code, "message": message}, "request_id": request_id},
    )


_ESCAPES = {"\t": "\\t", "\r": "\\r", "\n": "\\n", "'": "\\'", '"': '\\"', "\\": "\\\\"}


def escape_default(entry: str) -> str:
    """Cut to 64 code points, then escape like Rust's `char::escape_default`."""
    out = []
    for ch in entry[:64]:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif 0x20 <= ord(ch) <= 0x7E:
            out.append(ch)
        else:
            out.append("\\u{%x}" % ord(ch))
    return "".join(out)


def take_scenario(
    server: MockServer, req: dict[str, Any], after_validation: bool
) -> Response | None:
    with server.lock:
        name = server.scenario
        if name is None or server.remaining <= 0:
            return None
        spec = SCENARIOS[name]
        if spec["after"] != after_validation:
            return None
        message = spec["message"]
        if name == "idempotency_key_reused" and req.get("idempotency_key") is None:
            return None
        if name == "unknown_category":
            body = req["body"]
            exclude = body.get("exclude") if isinstance(body, dict) else None
            if not (
                isinstance(exclude, list) and exclude and isinstance(exclude[0], str)
            ):
                return None
            message = message.format(entry=escape_default(exclude[0]))
        server.remaining -= 1
        if spec["status"] == 0:
            return 0, {}, None
        headers = {"Retry-After": "1"} if spec["retry_after"] else {}
        return _error(server, spec["status"], spec["code"], message, headers)


def find_detections(text: str) -> list[dict[str, Any]]:
    out = []
    for m in _PATTERN.finditer(text):
        kind, entity_id, _ = ENTITIES[m.group(0)]
        out.append(
            {
                "text": m.group(0),
                "type": kind,
                "start": m.start(),
                "end": m.end(),
                "entity_id": entity_id,
            }
        )
    return out


def placeholders_for(
    text: str, detections: list[dict[str, Any]]
) -> tuple[str, list[dict[str, Any]]]:
    badges: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    pieces: list[str] = []
    pos = 0
    for d in detections:
        entry = badges.get(d["entity_id"])
        if entry is None:
            label = ENTITIES[d["text"]][2]
            counts[label] = counts.get(label, 0) + 1
            entry = {
                "placeholder": f"[{label}_{counts[label]}]",
                "entity_id": d["entity_id"],
                "type": d["type"],
                "text": d["text"],
            }
            badges[d["entity_id"]] = entry
        pieces.append(text[pos : d["start"]])
        pieces.append(entry["placeholder"])
        pos = d["end"]
    pieces.append(text[pos:])
    return "".join(pieces), list(badges.values())


def replace_for(
    text: str, detections: list[dict[str, Any]]
) -> tuple[str, list[dict[str, Any]]]:
    replacements: list[dict[str, Any]] = []
    pieces: list[str] = []
    pos = 0
    for d in detections:
        fake = FAKES[d["text"]]
        replacements.append(
            {"start": d["start"], "end": d["end"], "type": d["type"], "value": fake}
        )
        pieces.append(text[pos : d["start"]])
        pieces.append(fake)
        pos = d["end"]
    pieces.append(text[pos:])
    return "".join(pieces), replacements


def _excluded(kind: str, exclude: Any) -> bool:
    if not isinstance(exclude, list):
        return False
    return any(
        isinstance(e, str) and (kind == e or kind.startswith(e + "."))
        for e in exclude
    )


def detect(server: MockServer, req: dict[str, Any]) -> Response:
    early = take_scenario(server, req, False)
    if early is not None:
        return early
    body = req["body"]
    if not isinstance(body, dict):
        return _error(server, 400, "invalid_request", "Body must be a JSON object.")
    model, text, output = body.get("model"), body.get("text"), body.get("output")
    if not isinstance(model, str) or not isinstance(text, str):
        return _error(
            server, 400, "invalid_request", "model and text must be strings."
        )
    if "output" in body and output not in ("detections", "placeholders", "replace"):
        return _error(
            server,
            400,
            "invalid_request",
            'output must be "detections", "placeholders" or "replace".',
        )
    late = take_scenario(server, req, True)
    if late is not None:
        return late
    exclude = body.get("exclude")
    detections = [
        d for d in find_detections(text) if not _excluded(d["type"], exclude)
    ]
    cost = (Decimal(len(text)) * Decimal("0.000001")).quantize(Decimal("0.00000001"))
    request_id = f"req_mock_{next(server.counter)}"
    result: dict[str, Any] = {
        "request_id": request_id,
        "model": model,
        "detections": detections,
        "usage": {"characters": len(text), "cost_usd": str(cost), "cost_eur": str(cost)},
    }
    if output == "placeholders":
        result["placeholder_text"], result["placeholders"] = placeholders_for(
            text, detections
        )
    elif output == "replace":
        result["replaced_text"], result["replacements"] = replace_for(text, detections)
    return 200, {"x-request-id": request_id}, result


def set_scenario(server: MockServer, req: dict[str, Any]) -> Response:
    body = req["body"]
    if not isinstance(body, dict) or "scenario" not in body:
        return _error(
            server, 400, "invalid_request", 'Body must be an object with "scenario".'
        )
    name = body["scenario"]
    if name is not None and (not isinstance(name, str) or name not in SCENARIOS):
        return _error(server, 400, "invalid_request", "Unknown scenario.")
    count = body.get("count", DEFAULT_COUNT)
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        return _error(server, 400, "invalid_request", "count must be an integer >= 1.")
    with server.lock:
        server.scenario, server.count, server.remaining = name, count, count
    return 200, {}, {"scenario": name, "count": count, "remaining": count}


def health(server: MockServer, req: dict[str, Any]) -> Response:
    return 200, {}, {"ok": True}


def requests_log(server: MockServer, req: dict[str, Any]) -> Response:
    return 200, {}, list(server.requests)


PLACEHOLDER_RE = re.compile(r"\[[A-Z][A-Z0-9_]*_\d+\]")
NO_PLACEHOLDER_ANSWER = "Thanks for your message. We will follow up soon."


def placeholders_in(text: str) -> list[str]:
    return list(dict.fromkeys(PLACEHOLDER_RE.findall(text)))


def model_answer(prompt: str) -> str:
    found = placeholders_in(prompt)
    if not found:
        return NO_PLACEHOLDER_ANSWER
    return "Thanks for your message. We will follow up with " + ", ".join(found) + "."


def _pieces(content: Any) -> list[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [
            b["text"]
            for b in content
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
        ]
    return []


def _words(text: str) -> int:
    return len(text.split())


def _openai_error(message: str) -> Response:
    return (
        400,
        {},
        {
            "error": {
                "message": message,
                "type": "invalid_request_error",
                "param": None,
                "code": None,
            }
        },
    )


def chat_completions(server: MockServer, req: dict[str, Any]) -> Response:
    body = req["body"]
    if not isinstance(body, dict):
        return _openai_error("Body must be a JSON object.")
    model, messages = body.get("model"), body.get("messages")
    if not isinstance(model, str):
        return _openai_error("model must be a string.")
    if not isinstance(messages, list) or not messages:
        return _openai_error("messages must be a non-empty list.")
    if body.get("stream") is True:
        return _openai_error("stream is not supported by this mock.")
    parts: list[str] = []
    for m in messages:
        if isinstance(m, dict):
            parts.extend(_pieces(m.get("content")))
    prompt = "\n".join(parts)
    answer = model_answer(prompt)
    pt, ct = _words(prompt), _words(answer)
    return (
        200,
        {},
        {
            "id": f"chatcmpl-mock-{next(server.counter)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": answer},
                    "finish_reason": "stop",
                    "logprobs": None,
                }
            ],
            "usage": {
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "total_tokens": pt + ct,
            },
        },
    )


def _anthropic_error(server: MockServer, message: str) -> Response:
    return (
        400,
        {},
        {
            "type": "error",
            "error": {"type": "invalid_request_error", "message": message},
            "request_id": f"req_mock_{next(server.counter)}",
        },
    )


def messages_route(server: MockServer, req: dict[str, Any]) -> Response:
    body = req["body"]
    if not isinstance(body, dict):
        return _anthropic_error(server, "Body must be a JSON object.")
    model, messages = body.get("model"), body.get("messages")
    max_tokens = body.get("max_tokens")
    if not isinstance(model, str):
        return _anthropic_error(server, "model must be a string.")
    if not isinstance(messages, list) or not messages:
        return _anthropic_error(server, "messages must be a non-empty list.")
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1:
        return _anthropic_error(server, "max_tokens must be an integer >= 1.")
    if body.get("stream") is True:
        return _anthropic_error(server, "stream is not supported by this mock.")
    parts = _pieces(body.get("system"))
    for m in messages:
        if isinstance(m, dict):
            parts.extend(_pieces(m.get("content")))
    prompt = "\n".join(parts)
    answer = model_answer(prompt)
    return (
        200,
        {},
        {
            "id": f"msg_mock_{next(server.counter)}",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [
                {"type": "thinking", "thinking": "", "signature": "mock"},
                {"type": "text", "text": answer},
            ],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": _words(prompt), "output_tokens": _words(answer)},
        },
    )


ROUTES: dict[tuple[str, str], Handler] = {
    ("POST", "/v1/detect"): detect,
    ("POST", "/v1/chat/completions"): chat_completions,
    ("POST", "/v1/messages"): messages_route,
    ("POST", "/_scenario"): set_scenario,
    ("GET", "/health"): health,
    ("GET", "/_requests"): requests_log,
}
UNRECORDED = {("GET", "/health"), ("GET", "/_requests"), ("POST", "/_scenario")}


class RequestHandler(BaseHTTPRequestHandler):
    server: MockServer

    def _serve(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0:
                raise ValueError
        except ValueError:
            self.close_connection = True
            self._send(*_error(self.server, 400, "invalid_request", "Bad Content-Length."))
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
        path = self.path.split("?", 1)[0]
        key = (self.command, path)
        body: Any = raw
        if raw:
            try:
                body = json.loads(raw)
            except ValueError:
                body = raw
        req = {"method": self.command, "path": path, "body": body}
        if key not in UNRECORDED:
            self.server.requests.append(dict(req))
        req["idempotency_key"] = self.headers.get("Idempotency-Key")
        handler = ROUTES.get(key)
        if handler is None:
            status, headers, payload = _error(
                self.server, 404, "not_found", f"No route for {self.command} {path}."
            )
        else:
            status, headers, payload = handler(self.server, req)
        if status == 0:
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return
        self._send(status, headers, payload)

    def _send(self, status: int, headers: dict[str, str], payload: Any) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _serve

    def log_message(self, format: str, *args: Any) -> None:
        pass


def make_server(
    port: int = 0, scenario: str | None = None, count: int = DEFAULT_COUNT
) -> MockServer:
    server = MockServer((HOST, port), RequestHandler)
    server.requests = []
    server.counter = itertools.count(1)
    server.scenario = scenario
    server.count = count
    server.remaining = count
    server.lock = threading.Lock()
    return server


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--scenario", choices=list(SCENARIOS))
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be an integer >= 1")
    server = make_server(args.port, args.scenario, args.count)
    print(f"opami mock listening on http://{HOST}:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
